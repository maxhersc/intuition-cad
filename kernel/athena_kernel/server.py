"""The request loop: one JSON object per line in, one per line out.

STDOUT BELONGS TO THE PROTOCOL. FreeCAD prints progress and solver chatter to
file descriptor 1, so the real stdout is duplicated and fd 1 is pointed at
stderr before anything that could print is imported. The MCP server
(`athena_mcp.py`) makes the same move for the same reason.

A SCRIPT EITHER HAPPENS OR IT DOES NOT. Each one runs inside a document
transaction; an exception aborts it, which restores every body and the
operation log exactly as they were (measured: section 9 of CAD_BACKEND.md).
"""
import contextlib
import io
import json
import math
import os
import sys
import time
import traceback

# newline="\n": on Windows a text stream would write "\r\n" (docs/WINDOWS.md).
_OUT = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8", newline="\n")
os.dup2(2, 1)

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

from . import (PROTOCOL, assembly, dyn_export, faults, geom, guard, helpers, imports,  # noqa: E402
               kinds, measure, mesh, model, ops, parts, pick, plus, print_plate, program,
               render, sandbox, state, visual)

PROGRAM_NAME = "<design program>"      # what program.py compiles a design program as
SCRIPT_NAME = "<fusion_script>"      # the name the harness's parsers look for

#: A kernel started with this in its environment runs scripts WITHOUT the fence
#: (sandbox.py). Only the tests that probe the kernel's own internals through a
#: script set it (they stub a private function, import a kernel module, kill
#: the process); the product never does, and a script cannot, because the kernel is
#: already running.
UNFENCED = os.environ.get("AI_CAD_KERNEL_UNFENCED") == "1"

#: What a script can use without importing anything. `kernel_client` pins the
#: harness's copy of this list against the kernel's own answer.
def script_globals():
    return {
        "App": App, "Part": Part, "math": math, "V": helpers.V,
        "ops": ops, "model": model, "helpers": helpers,
        "assembly": assembly, "measure": measure, "pick": pick,
        "KernelError": model.KernelError,
        "doc": model.doc,
        "body": model.shape_of, "get_body": model.get_body,
        "add_body": model.add_body, "set_body": model.set_shape,
        "remove_body": model.remove_body, "rename_body": model.rename_body,
        "body_names": model.body_names, "bbox": model.bbox,
        "param": model.param,
        "genus": model.genus, "log": model.log,
        "face_xy": helpers.face_xy, "face_xz": helpers.face_xz,
        "round_loop": helpers.round_loop, "cap_face": helpers.cap_face,
        "flat_faces": helpers.flat_faces, "pick_edges": helpers.pick_edges,
        "one_solid": helpers.one_solid,
        # The research arm's whole-design program (`geom.py`); the harness
        # calls it, and no catalog action or prompt names it.
        "geom_program": geom.run,
        "geom_file_breps": geom.file_breps,
        "plus": plus,
        # The product's `program` tool: the whole design as one FreeCAD Part
        # program, run fenced and replacing the design (`program.py`).
        "program_run": program.run,
    }


def bare_globals():
    """What a script gets with `bare: true`: FreeCAD, and the document's bodies.

    Condition K of the benchmark (`FRONTIER.md` §4.3, `BENCHMARK.md` §7) is a
    model with a CAD kernel and nothing of Intuition CAD's. `ops`, `assembly` and
    `helpers` are the action catalog's kernel half, so a bare script cannot
    see them; what is left is FreeCAD's own API and the four calls that put a
    shape in the design, change it, read it back and take it out, without
    which `state` and `render` would have nothing to show.
    """
    return {
        "App": App, "Part": Part, "math": math,
        "add_body": model.add_body, "set_body": model.set_shape,
        "body": model.shape_of, "remove_body": model.remove_body,
    }


#: Kernel calls that change geometry, and the feature a hand-written script
#: using one is logged as. The checks read these names: a fillet has to read
#: as a fillet whether an operation made it or a script did.
_CALL_KINDS = (
    ("makeFillet", "FilletFeature"), ("makeChamfer", "ChamferFeature"),
    ("makeThickness", "ShellFeature"), ("makeOffsetShape", "ShellFeature"),
    ("revolve", "RevolveFeature"), ("extrude", "ExtrudeFeature"),
    ("makePipeShell", "SweepFeature"), ("makePipe", "SweepFeature"),
    ("makeLoft", "LoftFeature"), (".fuse", "JoinFeature"),
    (".cut", "CutFeature"), (".common", "IntersectFeature"),
)


def _script_kind(script):
    kinds = []
    for needle, kind in _CALL_KINDS:
        if needle in script and kind not in kinds:
            kinds.append(kind)
    return "+".join(kinds) if kinds else "ScriptFeature"


def _short_error():
    """The traceback, cut down to the caller's own frames and the message.

    The frames inside this package are noise to whoever wrote the script, and
    the harness keeps only the END of a long error, where a refusal written
    here carries its meaning at the start.
    """
    kind, value, tb = sys.exc_info()
    lines = ["Traceback (most recent call last):"]
    for frame in traceback.extract_tb(tb):
        if frame.filename == SCRIPT_NAME:
            lines.append(f'  File "{SCRIPT_NAME}", line {frame.lineno}')
        elif frame.filename == PROGRAM_NAME:
            # the line of the person's own program that raised, and what it says
            lines.append(f'  File "{PROGRAM_NAME}", line {frame.lineno}')
            if frame.line:
                lines.append(f"    {frame.line.strip()}")
    name = "ValueError" if isinstance(value, model.KernelError) else kind.__name__
    lines.append(f"{name}: {value}")
    if str(value).strip() == "Null input shape":
        lines.append(NULL_INPUT)
    return "\n".join(lines)


#: What FreeCAD's bare "Null input shape" means, said under it. Checked on
#: FreeCAD 1.1.4: `makeFillet(r, [])` and `makeChamfer(d, [])` raise exactly
#: this, so in the benchmark it was an edge selection that matched nothing
#: (4 calls, KERNEL_FAILURES.md); an empty `Part.Shape()` handed to an
#: operation raises it too.
NULL_INPUT = ("(FreeCAD raises \"Null input shape\" when an operation is given "
              "nothing to work on: for makeFillet or makeChamfer, an edge list "
              "that matched no edge; otherwise an empty Part.Shape(). Check "
              "that the list on that line is not empty.)")


def _state():
    try:
        return state.export()
    except Exception as exc:
        return {"error": f"state export failed: {exc}", "bodies": [],
                "sketches": [], "parameters": [], "timeline": [],
                "components": [], "joints": [], "motion_links": []}


def _autosave():
    """Save the active design where a restarted kernel will find it. Returns
    that file, or None when nothing was saved."""
    path = model.autosave_path(model.active_design())
    if not path:
        return None
    try:
        model.doc().saveCopy(path)
    except Exception:
        return None
    return path


def _render(request):
    paths = request.get("render")
    if not isinstance(paths, dict) or not paths:
        return False
    try:
        return "iso" in render.render_views(paths)
    except Exception:
        return False


class PostconditionFailed(Exception):
    """A guarded script's declared postconditions were not met. Raised INSIDE
    the script's transaction so the ordinary failure path aborts it."""

    fault_kind, fault_stage = "validation", "verify"

    def __init__(self, violated, measured):
        super().__init__("; ".join(violated))
        self.violated, self.measured = violated, measured


def _guard_snapshot():
    """Every body as `guard` reads it: volume, validity, pieces, through-holes,
    exact box, and a key that changes exactly when the body does."""
    prints = model.fingerprint()
    snap = {}
    for obj in model.bodies():
        shape = model.shape_of(obj)
        bb = model.bbox(shape)
        snap[obj.Label] = {
            "volume": shape.Volume,
            "valid": bool(shape.Solids) and shape.isValid(),
            "lumps": state.lump_count(shape),
            "holes": model.genus(shape),
            "bbox": [bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax],
            "key": (prints.get("body:" + obj.Label), round(shape.Volume, 3)),
        }
    return snap


def handle_execute_script(request):
    script = request.get("script") or ""
    document = model.doc()
    out = io.StringIO()
    # `expect` makes it a GUARDED script (guard.py): the change it declares is
    # checked inside the transaction, and a miss aborts it. A bad declaration
    # is refused before anything runs.
    expect = None
    if request.get("expect") is not None:
        expect, problems = guard.parse(request["expect"])
        if problems:
            return {"status": "failure", "stdout": "", "state": _state(),
                    "fault": faults.label("validation", "ValueError", "input"),
                    "error": "ValueError: the script was NOT run; its postconditions "
                             "cannot be read: " + "; ".join(problems),
                    "render_updated": False, "rollback": {"aborted": False}}
    before_log = len(model.timeline())
    before = model.fingerprint()
    before.pop("params", None)
    snapshot = _guard_snapshot() if expect is not None else None
    document.openTransaction("script")
    sandbox.begin()
    stage = "parse"
    try:
        code = compile(script, SCRIPT_NAME, "exec")
        # Only what a script may use: math, FreeCAD and the kernel's own names
        # (sandbox.py). Refused before anything runs, inside the transaction,
        # so the design is exactly as it was. This also replaced the research
        # arms' own switch (ATHENA_SCRIPT_SANDBOX, 2026-11-26): every agent
        # script is fenced, the arms' included.
        stage = "fence"
        problems = [] if UNFENCED else sandbox.check(script)
        if problems:
            raise sandbox.SandboxError(sandbox.refusal(problems))
        namespace = bare_globals() if request.get("bare") else script_globals()
        if request.get("bare") and request.get("with_assembly"):
            # The research arm `freecad-python`: FreeCAD's API, plus the three
            # calls that declare parts and joints (the scorer reads joints).
            namespace.update({"make_part": assembly.make_component,
                              "make_joint": assembly.joint,
                              "joint_limit": assembly.joint_limit})
        if request.get("bare") and request.get("with_plus"):
            # The research arm `freecad-plus`: FreeCAD's API, plus frames,
            # explicit parts and joints, measurements and requirements
            # (`plus.py`).
            namespace.update(plus.API)
        if not UNFENCED:
            namespace = sandbox.sandboxed(namespace)
        stage = "run"
        with contextlib.redirect_stdout(out):
            exec(code, namespace)
            if request.get("bare") and request.get("with_plus"):
                # `mount(...)` declared before its carrier is in a part waits; a
                # program run makes it at its end, and a script of this arm does
                # the same at the end of each script, saying what still waits.
                for mt, why in plus.resolve_mounts():
                    print(f"mount: {mt['body']!r} on {mt['on']!r} is not made yet ({why}): "
                          f"there is no joint until a later script files the carrier in a part")
        if sandbox.REFUSED:
            # the script caught a refusal and carried on: it still fails
            raise sandbox.SandboxError(sandbox.REFUSED[0] + " " + sandbox.ALLOWED_SAY)
        # A script that changed the design without going through an
        # operation still has to show up in the log, or the harness reads it
        # as one that built nothing. Parameters alone are not a build step:
        # they were never on Fusion's timeline either, and a step that only
        # writes them is what the no-progress guard is meant to count.
        after = model.fingerprint()
        after.pop("params", None)
        if len(model.timeline()) == before_log and after != before:
            model.log(_script_kind(script), base="Script")
        document.recompute()
        held = None
        if expect is not None:
            bad, measured = guard.verify(snapshot, _guard_snapshot(), expect)
            if bad:
                raise PostconditionFailed(bad, measured)
            held = {"held": True, "measured": measured}
        document.commitTransaction()
    except BaseException as exc:
        violated = exc if isinstance(exc, PostconditionFailed) else None
        error = _short_error()
        if violated is not None:
            error = ("PostconditionError: the script ran, but its declared "
                     "postconditions were not met, so it was rolled back and the "
                     "design is exactly as it was:\n- " + "\n- ".join(violated.violated))
        try:
            document.abortTransaction()
        except Exception as exc2:
            error += f"\n(rollback failed: {exc2})"
        reply = {"status": "failure", "stdout": out.getvalue(), "error": error,
                 "fault": faults.of(exc, stage, (SCRIPT_NAME, PROGRAM_NAME)),
                 "state": _state(), "render_updated": False,
                 "rollback": {"aborted": True}}
        if violated is not None:
            reply["postconditions"] = {"held": False, "violated": violated.violated,
                                       "measured": violated.measured}
        return reply
    model.remember(document)
    reply = {"status": "success", "stdout": out.getvalue(), "error": None,
             "state": _state(), "render_updated": _render(request),
             "autosave": _autosave(),
             # what the fence SAYS of a script that ran (an unseeded random
             # draw): never a refusal (FULL_ANSWERS.md §2)
             "notes": sandbox.said()}
    if held is not None:
        reply["postconditions"] = held
    return reply


def handle_get_state(request):
    return {"status": "success", "stdout": "", "error": None,
            "state": _state(), "render_updated": False}


def handle_revert(request):
    """Take the design back to a recorded baseline."""
    document = model.doc()
    wanted = str(request.get("design_name") or "")
    if wanted and wanted != document.Label:
        return {"status": "failure", "stdout": "", "state": _state(),
                "error": (f"refusing to revert: the baseline was recorded in "
                          f"{wanted!r} and the open design is "
                          f"{document.Label!r}"), "render_updated": False}
    marker = int(request.get("timeline_marker") or 0)
    keep = set(request.get("param_names") or [])
    dropped = model.revert_to(marker, keep, document)
    if dropped is None:
        return {"status": "failure", "stdout": "", "state": _state(),
                "error": ("could not revert: the kernel has no record of the "
                          "design that early (it was restarted since)"),
                "render_updated": False,
                "rollback": {"undone": 0, "complete": False}}
    return {"status": "success", "stdout": "", "error": None,
            "state": _state(), "render_updated": False,
            "rollback": {"undone": dropped, "complete": True},
            "autosave": _autosave()}


def handle_new_document(request):
    label = str(request.get("label") or "Intuition CAD")
    design = request.get("design")
    if design:
        model.new_design(str(design), label)
    else:
        model.new_document(label)
    return {"status": "success", "stdout": "NEW DOCUMENT", "error": None,
            "state": _state(), "render_updated": False,
            "autosave": _autosave()}


def handle_open_document(request):
    path = str(request.get("path") or "")
    design = request.get("design")
    if design:
        model.open_design(str(design), path)
    else:
        opened = App.openDocument(path)
        opened.UndoMode = 1
        App.setActiveDocument(opened.Name)
        if opened.getObject(model.META) is None:
            raise model.KernelError(f"{path} is not an Intuition CAD design")
        model.history(opened)
    return {"status": "success", "stdout": "", "error": None,
            "state": _state(), "render_updated": False}


def handle_save_document(request):
    path = str(request.get("path") or "")
    model.doc().saveCopy(path)
    return {"status": "success", "stdout": path, "error": None,
            "state": {}, "render_updated": False}


def handle_close_document(request):
    """Close a design for good. Answers `closed: false` for one not held."""
    design = str(request.get("design") or "")
    if not design:
        raise model.KernelError("close_document needs a design")
    closed = model.close_design(design)
    return {"status": "success", "stdout": "", "error": None, "state": {},
            "render_updated": False, "closed": closed}


def handle_designs(request):
    """Which designs are open, which are saved aside, and which is active."""
    return {"status": "success", "stdout": "", "error": None, "state": {},
            "render_updated": False, **model.designs(),
            "active": model.active_design()}


def handle_export(request):
    """Write the bodies to STEP, STL or 3MF, chosen by the path's extension."""
    path = str(request.get("path") or "")
    names = request.get("bodies")
    # a placed `reference` is there to check a fit, not to be made: left out
    # unless it is asked for by name
    objs = [o for o in model.bodies()
            if (o.Label in names if names else not parts.is_reference(o))]
    if not objs:
        raise model.KernelError("there is nothing to export")
    ext = os.path.splitext(path)[1].lower()
    if ext in (".step", ".stp"):
        Part.export(objs, path)
    elif ext == ".brep":
        # A project component (`components.py`): the exact solid, kept in the
        # design's coordinates so its interface frames stay where they were
        # written. One body is itself; several are one compound.
        shapes = [model.shape_of(o).copy() for o in objs]
        shape = shapes[0] if len(shapes) == 1 else Part.Compound(shapes)
        shape.exportBrep(path)
        box = model.bbox(shape)
        return {"status": "success", "stdout": path, "error": None, "state": {},
                "render_updated": False, "bytes": os.path.getsize(path),
                "size_mm": [box.XLength, box.YLength, box.ZLength]}
    elif ext in (".stl", ".3mf", ".obj"):
        import Mesh
        Mesh.export(objs, path)
    else:
        raise model.KernelError(
            f"cannot export to {ext!r}: use .step, .stl, .3mf, .obj or .brep")
    return {"status": "success", "stdout": path, "error": None, "state": {},
            "render_updated": False, "bytes": os.path.getsize(path)}


def handle_print_plates(request):
    """The made bodies as print-ready 3MF plates in `dir` (`print_plate.py`): turned,
    flat on the bed, apart. `up` {body: direction} is the call's; `default_up` (one
    direction, or {body: direction}) is the project's own (`up` in `[print]`), used for a
    body the call names none for. Reads the design and changes nothing."""
    folder, stem = str(request.get("dir") or ""), str(request.get("stem") or "print")
    named = request.get("bodies")
    held = {o.Label: o for o in model.bodies()}
    left = {} if named else {n: kinds.kind_of(o)[0] for n, o in held.items()
                             if kinds.kind_of(o)[0] != "made"}
    names = [n for n in held if (n in named if named else n not in left)]
    names = [n for n in names if model.shape_of(held[n]).Solids]
    if not names:
        raise model.KernelError("there is no made solid body to print")
    try:
        bed = print_plate.bed_of(request.get("bed_mm"))
        asked = {n: print_plate.direction(v) for n, v in (request.get("up") or {}).items()}
    except ValueError as exc:
        raise model.KernelError(str(exc)) from None
    groups = [[str(n) for n in g] for g in request.get("together") or []]
    said = [n for g in groups for n in g]
    for n in [*said, *asked]:
        if n not in names:
            raise model.KernelError(f"{n!r} is not a body being printed; those are "
                                    f"{', '.join(names)}")
    if len(set(said)) != len(said):
        raise model.KernelError("a body can be in one `together` group only")
    groups += [[n] for n in names if n not in said]
    default = request.get("default_up")
    standing, notes = {}, []
    for n in names:
        raw = default.get(n) if isinstance(default, dict) else default
        if raw is not None and n not in asked:
            try:
                standing[n] = print_plate.direction(raw)
            except ValueError as exc:
                notes.append(f"in project.toml [print], {exc}; it was not used")
    pieces, ups, own = [], {}, {}
    for index, group in enumerate(groups):
        points, triangles, flats, closed = [], [], [], True
        for n in group:
            shape = model.shape_of(held[n])
            verts, faces, planes, whole = mesh.for_print(shape)
            closed = closed and whole
            base = len(points)
            points += verts
            triangles += [(a + base, b + base, c + base) for a, b, c in faces]
            flats += planes
            if n in asked:
                ups[index] = asked[n]
            elif n in standing:
                own.setdefault(index, standing[n])
        if index in own:
            ups.setdefault(index, own[index])
        pieces.append({"names": group, "points": points, "triangles": triangles,
                       "flats": mesh.largest(flats), "closed": closed})
    laid = print_plate.lay_out(
        pieces, lambda n: os.path.join(folder, stem + ("" if n == 1 else f"-{n}") + ".3mf"),
        bed, ups, request.get("overhang_deg"))
    return {"status": "success", "stdout": "", "error": None, "state": {},
            "render_updated": False, "left_out": left, "notes": sorted(set(notes)),
            "from_project": sorted({n for i, d in own.items() if ups[i] is d
                                    for n in pieces[i]["names"]}), **laid}


def handle_export_bodies(request):
    """Write every body of the design as its own exact BREP file in
    `request["dir"]`, in the design's coordinates, and answer what was written:
    `bodies: [{name, brep, stamps: {material, library}}]`. This is how one
    design's solids reach another design's kernel (an assembly's `use(...)`,
    `program.py`): a BREP keeps the solid exactly, nothing is meshed. Reads the
    design and changes nothing. A `placed` library part (`reference`) is left
    out, as `export` leaves it out."""
    folder = str(request.get("dir") or "")
    if not folder:
        raise model.KernelError("export_bodies needs `dir`: where to write the files")
    os.makedirs(folder, exist_ok=True)
    written = []
    for index, obj in enumerate(o for o in model.bodies() if not parts.is_reference(o)):
        shape = model.shape_of(obj)
        path = os.path.join(folder, f"{index:03d}.brep")
        shape.exportBrep(path)
        stamps = {}
        for key in program.CARRIED_STAMPS:
            value = model.stamp_of(obj, key)
            if value is not None:
                stamps[key] = value
        written.append({"name": obj.Label, "brep": path, "stamps": stamps})
    if not written:
        raise model.KernelError("the design has no body to export")
    return {"status": "success", "stdout": "", "error": None, "state": {},
            "render_updated": False, "bodies": written,
            "mounts": program.exported_mounts()}


def handle_import_file(request):
    """Read another CAD's file (`path`: a STEP, or an STL, 3MF or OBJ mesh) and
    write one exact BREP per body into `dir` (`imports.read`). This is the
    HARNESS reading a file for a design's `import_step(...)`, outside any
    program and its fence; it opens a scratch document and closes it, and the
    design the kernel holds is not touched. A file that cannot be read at all
    is a failure in words; what inside it is not a body is `not_read`."""
    path, folder = str(request.get("path") or ""), str(request.get("dir") or "")
    if not path or not folder:
        raise model.KernelError("import_file needs `path` (the file) and `dir` "
                                "(where to write the bodies)")
    try:
        read = imports.read(path, folder)
    except imports.ImportError_ as exc:
        raise model.KernelError(str(exc)) from None
    return {"status": "success", "stdout": "", "error": None, "state": {},
            "render_updated": False, **read}


def handle_mesh(request):
    payload = mesh.scene(request.get("deflection_mm"))
    path = request.get("path")
    if path:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        payload = {"path": path, "bodies": len(payload["bodies"]),
                   "deflection_mm": payload["deflection_mm"]}
    return {"status": "success", "stdout": "", "error": None, "state": {},
            "render_updated": False, "mesh": payload}


def handle_part_mesh(request):
    """A library part's triangles (`mesh.part_scene`), written to `path`.
    Builds in no document: it acts on no design and needs none."""
    payload = mesh.part_scene(request.get("spec") or {}, request.get("deflection_mm"))
    path = request.get("path")
    if path:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        payload = {"path": path, "bodies": len(payload["bodies"]),
                   "deflection_mm": payload["deflection_mm"]}
    return {"status": "success", "stdout": "", "error": None, "state": {},
            "render_updated": False, "mesh": payload}


def handle_measure(request):
    """Answer one measurement (`measure.py`). Reads the design, changes nothing:
    no transaction, no log entry, no history step."""
    answer = measure.run(request.get("query"), request.get("args"))
    return {"status": "success", "stdout": "", "error": None, "state": {},
            "render_updated": False, "measurement": answer}


def handle_render(request):
    """Draw the design: one PNG per view named in `render`. `options` (a
    section, a pose, only some bodies, labels; `render.render_views`) change
    what is drawn and never the design: no transaction, no history step."""
    options = request.get("options")
    if options:
        drawn = render.render_views(request.get("render") or {}, options=options)
        return {"status": "success", "stdout": "", "error": None, "state": {},
                "render_updated": False, "views": drawn["views"], "drawn": drawn}
    written = render.render_views(request.get("render") or {})
    return {"status": "success", "stdout": "", "error": None, "state": {},
            "render_updated": "iso" in written, "views": written}


def _describe(target, name):
    """What *name* is and how to use it, from the live object."""
    import inspect
    lines = []
    if callable(target):
        try:
            lines.append(f"{name}{inspect.signature(target)}")
        except (TypeError, ValueError):
            lines.append(f"{name}(...)")
    else:
        lines.append(f"{name}: {type(target).__name__}")
    doc = inspect.getdoc(target) or ""
    if doc:
        lines.extend(doc.splitlines()[:14])
    if inspect.ismodule(target) or inspect.isclass(target):
        members = [m for m in dir(target) if not m.startswith("_")]
        calls = [m for m in members if callable(getattr(target, m, None))]
        reads = [m for m in members if m not in calls]
        if calls:
            lines.append("call: " + ", ".join(calls[:60])
                         + (" ..." if len(calls) > 60 else ""))
        if reads:
            lines.append("read: " + ", ".join(reads[:40])
                         + (" ..." if len(reads) > 40 else ""))
    return "\n".join(lines)


def handle_lookup(request):
    """Answer a builder's question about a name, from the running kernel."""
    query = str(request.get("query") or "").strip().strip("`()")
    scope = dict(script_globals())
    scope.update({"Shape": Part.Shape, "Face": Part.Face, "Edge": Part.Edge,
                  "Wire": Part.Wire, "Solid": Part.Solid})
    parts = [p for p in query.split(".") if p]
    # An action asked for by its bare name is the operation of that name:
    # `joint` means `ops.joint`. The first live hinge asked exactly that and
    # was told the name does not exist.
    if parts and parts[0] not in scope and hasattr(ops, parts[0]):
        parts.insert(0, "ops")
    if not parts:
        answer = ("Ask about a name: `ops.shell_body`, `Part.makeCylinder`, "
                  "`Shape.makeFillet`, `face_xy`. The operations are: "
                  + ", ".join(handle_describe({})["ops"]))
    elif parts[0] not in scope:
        import difflib
        close = difflib.get_close_matches(parts[0], sorted(scope), n=3)
        answer = (f"`{parts[0]}` is not a name a script has here."
                  + (f" Closest: {', '.join(close)}." if close else "")
                  + " A script can use: " + ", ".join(sorted(script_globals())))
    else:
        target, walked = scope[parts[0]], parts[0]
        answer = None
        for attr in parts[1:]:
            if not hasattr(target, attr):
                import difflib
                have = [m for m in dir(target) if not m.startswith("_")]
                close = difflib.get_close_matches(attr, have, n=4, cutoff=0.5)
                answer = (f"`{walked}` has no `{attr}`."
                          + (f" Closest: {', '.join(close)}." if close else ""))
                break
            target, walked = getattr(target, attr), walked + "." + attr
        if answer is None:
            answer = _describe(target, walked)
    return {"status": "success", "stdout": "", "error": None, "state": {},
            "render_updated": False, "answer": answer}


def handle_describe(request):
    """What this kernel offers: script names, operations and their arguments.

    The harness keeps its own copies of the first two so a script can be
    checked with no kernel running; the tests hold those copies to this.
    """
    import inspect
    found = {}
    for name in dir(ops):
        target = getattr(ops, name)
        if (name.startswith("_") or not inspect.isfunction(target)
                or not target.__module__.startswith(ops.__package__ + ".")
                or target.__module__.endswith((".helpers", ".model"))):
            continue
        found[name] = [
            {"name": p.name, "required": p.default is inspect.Parameter.empty,
             # a plain literal default, so the harness can hold its own
             # replay defaults to the kernel's (`Slot.replay_default`)
             **({"default": p.default} if isinstance(
                 p.default, (int, float, str, bool, type(None))) else {})}
            for p in inspect.signature(target).parameters.values()]
    return {"status": "success", "stdout": "", "error": None, "state": {},
            "render_updated": False,
            "globals": sorted(script_globals()),
            "ops": sorted(found), "signatures": found}


HANDLERS = {
    "execute_script": handle_execute_script,
    "get_state": handle_get_state,
    "revert": handle_revert,
    "new_document": handle_new_document,
    "open_document": handle_open_document,
    "save_document": handle_save_document,
    "close_document": handle_close_document,
    "designs": handle_designs,
    "export": handle_export,
    "export_bodies": handle_export_bodies,
    "print_plates": handle_print_plates,
    "import_file": handle_import_file,
    "mesh": handle_mesh,
    "part_mesh": handle_part_mesh,
    "measure": handle_measure,
    "dynamics_export": dyn_export.handle_request,
    "render": handle_render,
    "visual": visual.handle_request,
    "describe": handle_describe,
    "lookup": handle_lookup,
}


#: The requests that act on a design's document. One that names a design
#: (`design`: the MCP server's design id) finds it activated first, so the
#: part it reads or changes is that design's and nobody else's.
ON_A_DESIGN = frozenset({
    "execute_script", "get_state", "revert", "save_document", "export",
    "export_bodies", "print_plates", "mesh", "measure", "render", "visual", "dynamics_export"})


def _dispatch(kind, request):
    handler = HANDLERS.get(kind)
    if handler is None:
        return {"status": "failure", "stdout": "", "state": {},
                "error": f"unknown request type {kind!r}",
                "render_updated": False}
    design = request.get("design")
    try:
        if design and kind in ON_A_DESIGN:
            model.activate(str(design))
        return handler(request)
    except BaseException as exc:
        return {"status": "failure", "stdout": "",
                "fault": faults.of(exc, faults.REQUEST_STAGES.get(kind, faults.OTHER)),
                "error": f"{type(exc).__name__}: {exc}",
                "state": _state(), "render_updated": False}


_PROFILES = [0]


def _profiled(kind, request):
    """`_dispatch`, under cProfile when `AI_CAD_KERNEL_PROFILE` names a folder
    (a measuring aid, off by default): one `<n>-<kind>.prof` per request."""
    folder = os.environ.get("AI_CAD_KERNEL_PROFILE")
    if not folder:
        return _dispatch(kind, request)
    import cProfile
    prof = cProfile.Profile()
    try:
        return prof.runcall(_dispatch, kind, request)
    finally:
        try:
            os.makedirs(folder, exist_ok=True)
            _PROFILES[0] += 1
            prof.dump_stats(os.path.join(folder, f"{_PROFILES[0]:03d}-{kind}.prof"))
        except OSError:
            pass


def _send(payload):
    _OUT.write(json.dumps(payload) + "\n")
    _OUT.flush()


def _configure():
    """Settings the kernel needs, written to its OWN settings folder.

    A part is routinely named after the body filed in it ('Lid' in 'Lid').
    FreeCAD renames the second of two equal labels unless told not to, and
    bodies and parts are told apart here by kind, never by label.
    """
    App.ParamGet("User parameter:BaseApp/Preferences/Document").SetBool(
        "DuplicateLabels", True)


def main():
    _configure()
    version = ".".join(str(v) for v in App.Version()[:3])
    _send({"ready": True, "protocol": PROTOCOL, "kernel": f"FreeCAD {version}",
           "python": sys.version.split()[0], "pid": os.getpid(),
           "settings": App.getUserConfigDir()})
    stdin = os.fdopen(os.dup(0), "r", encoding="utf-8")
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except ValueError:
            _send({"request_id": None, "status": "failure",
                   "error": "request was not JSON"})
            continue
        kind = request.get("type")
        if kind == "quit":
            break
        started = time.time()
        reply = _profiled(kind, request)
        reply["request_id"] = request.get("request_id")
        reply["seconds"] = round(time.time() - started, 3)
        reply["timestamp"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        _send(reply)
    _send({"bye": True})
    _OUT.flush()
    os._exit(0)

