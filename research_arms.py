"""The experiment's arms: one MCP server, different ways to AUTHOR the design.

RESEARCH CODE (`CAD_RESEARCH.md`), selected by `ATHENA_ARM` when
`athena_mcp.py` starts; with no arm set the server is exactly the product.

Every arm keeps the same HARNESS tools, so the only thing that differs is how
the agent builds geometry:

    begin  state  part  measure  accept  check  done  render

and adds its own BUILD tools:

    typed           the product: one typed tool per catalog action, `script`
                    and `rewind` (Intuition CAD's toolset as shipped)
    kernel-python   `script` only: Python against the same kernel functions
                    the typed tools call (`ops.<id>(...)`, `assembly`, `pick`)
    geom-python     `program` only: ONE ordinary Python program that builds the
                    whole design with a small explicit geometry API
                    (`kernel/athena_kernel/geom.py`), rerun from scratch each time
    freecad-python  `script` only, FreeCAD's own `Part` API with nothing of
                    Intuition CAD's beyond declaring parts and joints
    geom-layout     geom-python, but a `layout` (axes and envelopes) must be
                    declared first, and every program is held to it
    geom-feedback   geom-python, and every program is answered with measured
                    interference between parts and a sweep of every joint

The prompt is the product's (`one_agent.SYSTEM`), with only its build
paragraphs replaced, so the instructions about the acceptance list, `check`
and `done` are word for word the same in every arm.
"""

from __future__ import annotations

import ast
import json
import os

import fusion_actions
import llm
import one_agent

ARM_ENV = "ATHENA_ARM"

HARNESS = ("begin", "state", "part", "measure", "accept", "check", "done", "render")

ARMS = {
    "typed": None,                       # None: every product tool, unchanged
    "kernel-python": ("script",),
    "geom-python": ("program",),
    "freecad-python": ("script",),
    "geom-layout": ("layout", "program"),
    "geom-feedback": ("program",),
    "b123d-python": ("program",),
    "freecad-sim": ("script", "simulate"),
    "freecad-plus": ("script", "simulate"),
    "freecad-gate": ("script", "simulate", "waive"),
}

#: exp2's shared harness prompt (#6 of REPORT.md's plan): the product prompt
#: cut to what a code-writing agent over MCP needs, under Claude Code's
#: 2,000-character cap on server instructions. The rules for `accept`, `check`
#: and `done` live in those tools' own descriptions, which arrive whole.
COMPACT = """You design parts and assemblies in a CAD kernel through tools. Millimetres, Z up.
- `state` reads the design as measured; take numbers from it or from `measure`,
  not from a picture (`render`).
- Before building, `accept` an acceptance list: 3 to 8 checkable items with the
  brief's numbers. `check` measures the design against it and the design rules;
  a BLOCKING finding is a defect to fix.
- `part` gives sourced sizes for screws, nuts and other library parts.
- A size the brief does not give is yours to choose; say what you chose.
- Call `done` when finished. It is refused while an item fails; name an item you
  cannot meet in `give_up`, with the reason.
"""

_SIMULATE = ("- `simulate` tests a machine when you choose: joint sweeps with the first\n"
             "  collision, reach, mass, balance, joint torque, beam and buckling. It\n"
             "  answers in numbers with their assumptions and changes nothing.\n")

_GATE = "- `done` also waits until each brief term is checked or `waive`d.\n"

WAIVE = {
    "name": "waive",
    "description": ("Say that a number or direction from the brief needs no acceptance "
                    "item or requirement, and why (e.g. it only describes a stand-in). "
                    "`done` is refused while a brief term is neither checked nor waived."),
    "inputSchema": {"type": "object", "properties": {
        "term": {"type": "string", "description": "The term exactly as listed."},
        "reason": {"type": "string"}}, "required": ["term", "reason"]},
}

_PLUS = """- Build with `script`: FreeCAD's own `Part` API (`Part`, `App`, `math`; no
  imports), one transaction per call. `add_body(name, shape)`, `set_body`,
  `body(name)`, `remove_body`.
- Added, all by name, nothing defaulted: `frame(name, origin, x="+X", z="+Z")`,
  `direction("+X")`, `make_part(name, [bodies], grounded=)`,
  `joint(name, moving=, fixed=, kind=, origin=, axis=, range=(lo, hi))` (positive
  turns `moving` right-handed about `axis`); measurements `bbox volume overlap
  clearance diametral(shaft, bore) farthest(name) angle_from(point, toward)
  strap_passes(body, at, size) wall sweep(joint, lo, hi)`.
- `require(id, expr, says)` checks what `accept` cannot: a direction, a fit, a
  motion, a strap or part passing through. `expr` is text over the measurements,
  e.g. "angle_from(farthest('Fore'), '+X') <= 10". Every script re-checks them
  with numbers; `done` is refused while one fails (or name it in `give_up`). You
  are told which brief numbers and directions no item or requirement names.
"""


#: The build123d arm's own Python (a separate virtual environment: OCP cannot
#: share a process with FreeCAD's OpenCascade) and its runner.
B123D_PYTHON = os.environ.get("ATHENA_BD_PYTHON",
                              os.path.expanduser("~/athena-bench/_venvs/b123d/bin/python"))
B123D_RUNNER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "research", "b123d_runner.py")
B123D_SECONDS = 300


def current() -> str | None:
    arm = os.environ.get(ARM_ENV, "").strip()
    if not arm:
        return None
    if arm not in ARMS:
        raise SystemExit(f"{ARM_ENV}={arm!r} is not an arm: {sorted(ARMS)}")
    return arm


# ── the prompt ──────────────────────────────────────────────────────────────

_BUILD = ("- Build with the action tools. Each one is a single guarded operation: it either\n"
          "  happens or it is refused and the part is unchanged, and a refusal says why.\n"
          "  Copy body names exactly. Every length is mm. Give `why` (one short line) so the\n"
          "  recipe reads as a plan.\n")
_SCRIPT = ("- When NO action fits (a feature the catalog does not have), `script` runs\n"
           "  kernel Python as one step. Declare the change it makes in `expect`, at least\n"
           "  which way the volume moves: the kernel checks it, and a script that misses is\n"
           "  rolled back with the numbers. Prefer an action when one fits; their guards\n"
           "  are tuned to their operation.\n")
_REWIND = ("- To change a part that already exists, use `rewind` (numbers on the recipe, then\n"
           "  a replay) rather than building a second copy.\n")
_CHECK_STEP = "Every build step also reports how many items pass."

GEOM_API = """\
THE GEOMETRY API (all lengths mm, world coordinates, Z up; every call says
where its result goes; nothing refers to a face or edge by a name)
  box(sx, sy, sz, center=(x, y, z))              axis-aligned, centred on center
  cylinder(d, h, center=(x, y, z), axis="z")     centred on center, along axis
  cone(d1, d2, h, center=..., axis="z")          d1 at the low end
  sphere(d, center=(x, y, z))
  extrude(points, h, plane="xy", at=0)           closed (u, v) outline in the plane
                                                 at offset `at`, pushed h along its
                                                 normal (+z for xy, +y for xz, +x for yz)
  revolve(points, axis="z", angle=360)           closed (r, h) outline turned about
                                                 the axis through the origin
  a + b   a - b   a & b                          join, cut, common
  s.move(x=, y=, z=)   s.rotate(deg, axis="z", about=(x, y, z))   s.mirror("yz", at=0)
  s.fillet(r, edges=...)   s.chamfer(d, edges=...)
        edges: "all" "vertical" "horizontal" "top" "bottom" "x" "y" "z", or a
        function of an Edge (e.length, e.center, e.direction, e.is_circle, e.radius)
  s.shell(t, open="top")                         hollow inward, leaving that side open
  s.volume   s.bbox (xmin, ymin, zmin, xmax, ymax, zmax)   s.size   s.edges
  overlap(a, b) -> mm3 shared      distance(a, b) -> mm apart
  body(name, solid)                              put a solid in the design (one piece)
  part(name, [body names], grounded=False)       bodies that move together; exactly
                                                 one part is grounded when there are joints
  joint(name, moving=part, fixed=part, kind="revolute"|"slider"|"rigid",
        origin=(x, y, z), axis="x"|"y"|"z", range=(lo, hi))
        a positive angle turns `moving` right-handed about +axis; range is
        degrees or mm from the pose as built
  math, pi, and `assert` for your own tests: a failed assert stops the program
  with its message, and the design stays as it was before this program."""

_PROGRAM = ("- Build with `program`: ONE ordinary Python program that builds the WHOLE\n"
            "  design (parameters at the top, arithmetic, loops, functions) with the\n"
            "  geometry API below. Every call to `program` replaces the design with what\n"
            "  that program builds, so to change the part, send the whole program again\n"
            "  with the change. A program either builds completely or is refused and the\n"
            "  design is unchanged, and a refusal says why. Write `assert`s for what must\n"
            "  hold (a gap, a clearance, a size): a failing assert refuses the program\n"
            "  with its message. Only `math` can be imported.\n")

_B123D = ("- Build with `program`: ONE ordinary Python program that builds the WHOLE\n"
          "  design with build123d (`from build123d import *`; algebra or builder mode).\n"
          "  Every call to `program` replaces the design with what that program builds,\n"
          "  so to change the part, send the whole program again with the change. A\n"
          "  program either builds completely or is refused and the design is\n"
          "  unchanged, and a refusal says why. Register each finished solid with\n"
          "  `body(name, shape)` (one solid each), group bodies that move together with\n"
          "  `part(name, [body names], grounded=False)` (exactly one part grounded when\n"
          "  there are joints) and declare motion with `joint(name, moving=part,\n"
          "  fixed=part, kind='revolute'|'slider'|'rigid', origin=(x, y, z),\n"
          "  axis='x'|'y'|'z', range=(lo, hi))`; build123d's own Joint objects are not\n"
          "  read. `overlap(a, b)` (mm3 shared) and `distance(a, b)` (mm) are in scope.\n"
          "  Write `assert`s for what must hold: a failing assert refuses the program\n"
          "  with its message. Only `build123d` and `math` can be imported. Lengths mm,\n"
          "  world coordinates, Z up.\n")

_KERNEL_SCRIPT = ("- Build with `script`: kernel Python, one step per call, that calls the\n"
                  "  kernel's operations (`ops.<name>(...)`, listed below with their\n"
                  "  arguments), plus `assembly`, `pick`, `body`, `bbox` and FreeCAD's `Part`.\n"
                  "  Each script runs as one transaction: it happens completely or not at\n"
                  "  all, and a failure says why. Declare the change it makes in `expect`, at\n"
                  "  least which way the volume moves: the kernel checks it and rolls back a\n"
                  "  script that misses. Copy body names exactly. Every length is mm.\n")

_FREECAD = ("- Build with `script`: Python against FreeCAD's own `Part` API (`Part`,\n"
            "  `App` and `math` are in scope; no imports). Put a solid in the design with\n"
            "  `add_body(name, shape)`, replace one with `set_body(name, shape)`, read\n"
            "  one with `body(name)`, remove one with `remove_body(name)`. Group bodies\n"
            "  that move together with `make_part(name, 'body1,body2', grounded='yes'|'no')`\n"
            "  and declare motion with `make_joint(name, moving_part, fixed_part,\n"
            "  'revolute'|'slider'|'rigid', origin_x_mm=, origin_y_mm=, origin_z_mm=,\n"
            "  axis='x'|'y'|'z')` and `joint_limit(name, min_angle_deg=, max_angle_deg=)`.\n"
            "  Each script runs as one transaction: it happens completely or not at\n"
            "  all. Every length is mm.\n")

_LAYOUT = ("- FIRST declare the machine's layout with `layout`, before any geometry: the\n"
           "  joint axes (a name, a point and a world axis each) and, for every part, the\n"
           "  box it must stay inside. Then build with `program`. A program whose joints\n"
           "  are not on declared axes, or whose parts leave their boxes, is refused with\n"
           "  the numbers. You may declare the layout again if the design needs it.\n")

_FEEDBACK = ("- After every program you are told, measured: every pair of parts that\n"
             "  overlap and by how much, and for every joint the first angle or travel at\n"
             "  which a part hits another (over the joint's range, or ±90° / ±50 mm when\n"
             "  none is set). Fix collisions before `done`.\n")


def _ops_reference() -> str:
    """The catalog as kernel calls: the same vocabulary as the typed tools."""
    lines = ["THE KERNEL OPERATIONS (call as ops.<name>(keyword=value, ...); mm and degrees)"]
    for action in fusion_actions.available():
        if action.id == "place_part":
            continue                        # needs the harness's library spec
        args = []
        for s in action.slots:
            note = s.describe
            if not s.required and s.default is not None:
                note += f" [default {s.default!r}]"
            elif not s.required:
                note += " [optional]"
            args.append(f"    {s.name} ({s.kind}): {note}")
        lines.append(f"  ops.{action.id}(...): {action.purpose}"
                     + (f" AFTERWARDS: {action.expect}" if action.expect else ""))
        lines.extend(args)
    return "\n".join(lines)


def instructions(arm: str) -> str:
    """The product's prompt with only the build paragraphs replaced, or, with
    `ATHENA_PROMPT=compact` (exp2) or for an exp2-only arm, COMPACT plus the
    arm's build paragraph."""
    if arm in ("freecad-sim", "freecad-plus", "freecad-gate") or os.environ.get("ATHENA_PROMPT") == "compact":
        build = {"freecad-python": _FREECAD, "freecad-sim": _FREECAD + _SIMULATE,
                 "freecad-plus": _PLUS + _SIMULATE, "b123d-python": _B123D,
                 "freecad-gate": _PLUS + _SIMULATE + _GATE,
                 "geom-python": _PROGRAM}.get(arm)
        if build is None:
            raise RuntimeError(f"no compact prompt for {arm}")
        text = COMPACT + build
        if arm == "geom-python":
            text += "\n" + GEOM_API + "\n"
        return text
    base = one_agent.SYSTEM
    for needle in (_BUILD, _SCRIPT, _REWIND):
        if needle not in base:
            raise RuntimeError("one_agent.SYSTEM changed; research_arms needs updating")
    if arm == "typed":
        return base
    build = {"kernel-python": _KERNEL_SCRIPT, "geom-python": _PROGRAM,
             "freecad-python": _FREECAD, "geom-layout": _LAYOUT + _PROGRAM,
             "geom-feedback": _PROGRAM + _FEEDBACK, "b123d-python": _B123D}[arm]
    text = base.replace(_BUILD, build).replace(_SCRIPT, "").replace(_REWIND, "")
    text = text.replace(_CHECK_STEP, "Every build reports how many items pass.")
    if arm.startswith("geom"):
        text += "\n" + GEOM_API + "\n"
    elif arm == "kernel-python":
        text += "\n" + _ops_reference() + "\n"
    return text


# ── the tools ───────────────────────────────────────────────────────────────

PROGRAM = {
    "name": "program",
    "description": ("Run ONE Python program that builds the whole design with the "
                    "geometry API in your instructions. It replaces the design. A "
                    "program that raises or fails an assert is refused and the design "
                    "is unchanged."),
    "inputSchema": {"type": "object", "properties": {
        "code": {"type": "string", "description": "The whole program."},
        "why": {"type": "string", "description": "One short line: what changed."}},
        "required": ["code"]},
}

LAYOUT = {
    "name": "layout",
    "description": ("Declare the machine's layout before geometry: its joint axes and "
                    "the box each part must stay inside. Programs are held to it."),
    "inputSchema": {"type": "object", "properties": {
        "axes": {"type": "array", "description": (
            "One per joint: {name, origin: [x, y, z] mm, axis: 'x'|'y'|'z'}"),
            "items": {"type": "object"}},
        "envelopes": {"type": "array", "description": (
            "One per part: {part, box: [xmin, ymin, zmin, xmax, ymax, zmax] mm}"),
            "items": {"type": "object"}},
        "notes": {"type": "string", "description": "What sits where, in words."}},
        "required": ["axes", "envelopes"]},
}

FREECAD_SCRIPT = {
    "name": "script",
    "description": ("Run Python against FreeCAD's Part API in the design, as one "
                    "transaction. See your instructions for the calls in scope."),
    "inputSchema": {"type": "object", "properties": {
        "code": {"type": "string"},
        "why": {"type": "string", "description": "One short line: what this step does."}},
        "required": ["code"]},
}


def tools(arm: str, product_tools: list[dict]) -> list[dict]:
    """The MCP tool list for *arm*, from the product's list."""
    builds = ARMS[arm]
    if builds is None:
        return product_tools
    keep = [t for t in product_tools if t["name"] in HARNESS]
    if "script" in builds and arm == "kernel-python":
        keep += [t for t in product_tools if t["name"] == "script"]
    if arm in ("freecad-python", "freecad-sim", "freecad-plus", "freecad-gate"):
        keep.append(FREECAD_SCRIPT)
    if "waive" in builds:
        keep.append(WAIVE)
    if "simulate" in builds:
        keep += [t for t in product_tools if t["name"] == "simulate"]
    if "layout" in builds:
        keep.append(LAYOUT)
    if "program" in builds:
        keep.append(PROGRAM)
    return keep


def allowed(arm: str, name: str, product_tools: list[dict]) -> bool:
    return any(t["name"] == name for t in tools(arm, product_tools))


# ── the arm-specific handlers ───────────────────────────────────────────────

class ArmState:
    """What an arm keeps across calls in one run."""

    def __init__(self):
        self.layout: dict | None = None
        self.waived: dict = {}
        self.layouts = 0
        self.programs = 0
        self.refused = 0


def _check_layout(layout) -> str:
    axes, envs = layout.get("axes"), layout.get("envelopes")
    if not isinstance(axes, list) or not isinstance(envs, list) or not envs:
        return "`axes` and `envelopes` must be lists, with at least one envelope"
    for a in axes:
        if not isinstance(a, dict) or str(a.get("axis", "")).lower() not in ("x", "y", "z"):
            return f"an axis needs name, origin [x, y, z] and axis 'x'|'y'|'z': {a!r}"
        try:
            [float(c) for c in a.get("origin")]
        except Exception:
            return f"axis {a.get('name')!r}: origin must be three numbers"
    for e in envs:
        try:
            box = [float(c) for c in e.get("box")]
            assert len(box) == 6 and all(box[i] < box[i + 3] for i in range(3))
        except Exception:
            return f"envelope {e!r}: box is [xmin, ymin, zmin, xmax, ymax, zmax] with min < max"
    return ""


#: Run in the kernel after a program: measured interference and joint sweeps.
_FEEDBACK_SCRIPT = """
_out = []
_parts = [p.Label for p in model.parts()]
for _i in range(len(_parts)):
    for _k in range(_i + 1, len(_parts)):
        _v = assembly.overlap_mm3(assembly.part_shape(_parts[_i]), assembly.part_shape(_parts[_k]))
        if _v > 1.0:
            _out.append('OVERLAP %s and %s share %.1f mm3 as built' % (_parts[_i], _parts[_k], _v))
for _j in model.meta()['joints']:
    if _j['motion'] not in ('revolute', 'slider', 'cylindrical'):
        continue
    _lo = _j['min'] if _j['min'] is not None else (-90.0 if _j['motion'] != 'slider' else -50.0)
    _hi = _j['max'] if _j['max'] is not None else (90.0 if _j['motion'] != 'slider' else 50.0)
    _unit = 'mm' if _j['motion'] == 'slider' else 'deg'
    for _end in (_hi, _lo):
        if abs(_end) < 1e-9:
            continue
        _n = max(2, int(abs(_end) // 5) + 1)
        _vals = [_end * _s / (_n - 1) for _s in range(_n)]
        try:
            _hits = assembly.swept_check(_j['name'], _vals)
        except Exception as _e:
            _out.append('SWEEP %s: could not sweep (%s)' % (_j['name'], _e))
            break
        _rest = dict(_hits[0][1]) if _hits else {}
        _first = None
        for _v, _with in _hits:
            _new = {p: mm3 for p, mm3 in _with.items() if mm3 - _rest.get(p, 0.0) > 1.0}
            if _new:
                _first = (_v, _new)
                break
        if _first is None:
            _out.append('SWEEP %s 0 to %+.0f %s: clear' % (_j['name'], _end, _unit))
        else:
            _out.append('SWEEP %s 0 to %+.0f %s: HITS at %+.0f %s: %s' % (
                _j['name'], _end, _unit, _first[0], _unit,
                ', '.join('%s %.1f mm3' % (p, mm3) for p, mm3 in _first[1].items())))
print('FEEDBACK=' + repr(_out))
"""


def _kernel_read(script: str, marker: str):
    reply = llm.send_request_to_fusion("execute_script", script=script, timeout=300,
                                       render=False)
    text = str(reply.get("stdout") or "")
    at = text.find(marker + "=")
    if reply.get("status") != "success" or at < 0:
        return None, str(reply.get("error") or "no answer")[-400:]
    try:
        return ast.literal_eval(text[at + len(marker) + 1:].strip().splitlines()[0]), ""
    except (ValueError, SyntaxError) as exc:
        return None, str(exc)


def handle(arm: str, ast_: ArmState, run, name: str, args: dict):
    """An arm's own tool, or None when *name* is a harness/product tool.
    *run* is the `one_agent._Run` of this run."""
    if name == "layout" and arm == "geom-layout":
        problem = _check_layout(args)
        if problem:
            return f"REFUSED: {problem}", True
        ast_.layout = {"axes": args["axes"], "envelopes": args["envelopes"]}
        ast_.layouts += 1
        run.run.log(one_agent.AGENT, {"tool": "layout"}, {"layout": args})
        return (f"Layout {ast_.layouts} declared: {len(args['axes'])} axes, "
                f"{len(args['envelopes'])} envelopes. Programs are now held to it."), False
    if name == "program":
        return _program(arm, ast_, run, args)
    if name == "script" and arm in ("freecad-python", "freecad-sim", "freecad-plus",
                                    "freecad-gate"):
        return _freecad_script(run, args, plus=(arm in ("freecad-plus", "freecad-gate")))
    if name == "done" and arm in ("freecad-plus", "freecad-gate"):
        refused = _plus_done(run, args)
        if refused is None and arm == "freecad-gate":
            refused = _gate_done(ast_, run)
        return refused
    if name == "waive" and arm == "freecad-gate":
        term = " ".join(str(args.get("term") or "").split())
        reason = " ".join(str(args.get("reason") or "").split())
        if not term or not reason:
            return "`waive` needs the `term` and a `reason`.", True
        ast_.waived[term.lower()] = reason
        return f"Waived {term!r}: {reason}", False
    return None


def _apply(run, response, code, why, tool):
    pl, ctx = run.pl, run.ctx
    ctx.state = response.get("state") or ctx.state
    ctx.state_text = llm.format_state_for_prompt(ctx.state)
    pl.emit("state", state=ctx.state, state_text=ctx.state_text)
    run.run.log(one_agent.AGENT, {"tool": tool, "why": why}, {**response, "script": code})


_B123D_KINDS = (("fillet", "fillet"), ("chamfer", "chamfer"), ("offset", "shell"),
                ("extrude", "extrude"), ("revolve", "revolve"), ("+", "join"), ("-", "cut"))


def _b123d(code: str) -> dict:
    """Run a build123d program in its own process, then file its bodies in the
    kernel. Returns a reply shaped like `run_script_in_fusion`'s."""
    import subprocess
    import tempfile
    work = tempfile.mkdtemp(prefix="athena-b123d-")
    src = os.path.join(work, "program.py")
    with open(src, "w", encoding="utf-8") as f:
        f.write(code)
    out = os.path.join(work, "out")
    try:
        proc = subprocess.run([B123D_PYTHON, "-I", B123D_RUNNER, src, out],
                              capture_output=True, text=True, timeout=B123D_SECONDS,
                              cwd=work)
    except subprocess.TimeoutExpired:
        return {"status": "failure", "error": f"the program ran over {B123D_SECONDS} s",
                "state": llm.get_fusion_state()}
    err_path = os.path.join(out, "error.json")
    if os.path.exists(err_path):
        with open(err_path, encoding="utf-8") as f:
            return {"status": "failure", "error": json.load(f)["error"],
                    "state": llm.get_fusion_state()}
    man_path = os.path.join(out, "manifest.json")
    if proc.returncode != 0 or not os.path.exists(man_path):
        return {"status": "failure",
                "error": f"the build123d process failed: {(proc.stderr or '')[-800:]}",
                "state": llm.get_fusion_state()}
    with open(man_path, encoding="utf-8") as f:
        manifest = json.load(f)
    used = [k for needle, k in _B123D_KINDS if needle in code]
    return llm.run_script_in_fusion(f"geom_file_breps({manifest!r}, used={used!r})")


def _plan_step(run, tool, why):
    """A plan line per build, as every typed action and script writes one, so the
    checks that read the plan see what the design is (its parts and joints)."""
    st = run.ctx.state or {}
    parts = [c.get("name") for c in st.get("components") or []]
    joints = [j.get("name") for j in st.get("joints") or []]
    line = f"[{tool}] {why}"
    if parts:
        line += f" (an assembly of separate parts: {', '.join(map(str, parts))}"
        line += f"; joints: {', '.join(map(str, joints))})" if joints else ")"
    run.ctx.plan["steps"].append(line)


def after_product_tool(arm: str, run, name: str, bad: bool) -> None:
    """kernel-python builds through the PRODUCT's `script` handler, which
    writes `[script] why` and nothing about parts; the other code arms write
    their parts and joints (`_plan_step`). Without this, a robot arm filed in
    seven parts with `ops.make_component` was blocked from `done` as "7
    separate bodies nothing describes as multi-part" (exp1, 2026-11-26)."""
    if arm != "kernel-python" or name != "script" or bad:
        return
    st = run.ctx.state or {}
    parts = [c.get("name") for c in st.get("components") or []]
    if not parts or not run.ctx.plan.get("steps"):
        return
    joints = [j.get("name") for j in st.get("joints") or []]
    line = f" (an assembly of separate parts: {', '.join(map(str, parts))}"
    line += f"; joints: {', '.join(map(str, joints))})" if joints else ")"
    run.ctx.plan["steps"][-1] += line


def _program(arm, ast_, run, args):
    code = str(args.get("code") or "")
    why = " ".join(str(args.get("why") or "").split())
    if not code.strip():
        return "`program` needs the whole program as `code`.", True
    if arm == "geom-layout" and ast_.layout is None:
        return ("REFUSED: declare the layout with `layout` first (joint axes and an "
                "envelope for every part)."), True
    ast_.programs += 1
    layout = ast_.layout if arm == "geom-layout" else None
    if arm == "b123d-python":
        response = _b123d(code)
    else:
        response = llm.run_script_in_fusion(f"geom_program({code!r}, layout={layout!r})")
    ok = response.get("status") == "success"
    _apply(run, response, code, why, "program")
    if not ok:
        run.failures += 1
        ast_.refused += 1
        err = str(response.get("error") or "")[-1500:].replace("<fusion_script>", "<harness>")
        return f"REFUSED (the design is unchanged):\n{err}", True
    notes = []
    run.actions += 1
    _plan_step(run, "program", why or "the whole design as one program")
    if arm == "geom-feedback":
        found, error = _kernel_read(_FEEDBACK_SCRIPT, "FEEDBACK")
        if found is None:
            notes.append(f"MEASURED: could not measure ({error})")
        else:
            notes.append("MEASURED:\n- " + ("\n- ".join(found) if found else
                                            "no part overlaps another; no joint to sweep"))
    stdout = str(response.get("stdout") or "").strip()[-1500:]
    text = (stdout + "\n" if stdout else "") + llm.state_digest(run.ctx.state)
    if notes:
        text += "\n" + "\n".join(notes)
    return text + run.acceptance_line(), False


_PLUS_REPORT = "print('PLUS=' + repr(plus.evaluate_all()))"


def plus_requirements():
    """The agent's own requirements, re-checked on the design as it stands."""
    rows, error = _kernel_read(_PLUS_REPORT, "PLUS")
    return rows, error


def _plus_lines(rows) -> str:
    if not rows:
        return "REQUIREMENTS: none yet (require(id, expr, says))."
    fails = [r for r in rows if not r["ok"]]
    out = [f"REQUIREMENTS: {len(rows) - len(fails)}/{len(rows)} hold"]
    out += [f"  {'PASS' if r['ok'] else 'FAIL'} {r['id']}: {r['says']} -> {r['value']}"
            for r in rows]
    return "\n".join(out)


def _brief_nudge(rows) -> str:
    brief = os.environ.get("ATHENA_BRIEF", "")
    if not brief:
        return ""
    import brief_terms
    texts = [f"{r.get('says', '')} {r.get('expr', '')}" for r in rows or []]
    left = brief_terms.uncovered(brief, texts)
    if not left:
        return "Every number and direction in the brief is named by a requirement."
    return ("In the brief, no requirement mentions yet: " + ", ".join(left[:20])
            + ". Decide for each whether it needs one.")


def uncovered_terms(ast_, run) -> list:
    """The brief's terms no acceptance item or requirement names, less the waived."""
    brief = os.environ.get("ATHENA_BRIEF", "")
    if not brief:
        return []
    import brief_terms
    rows, _ = plus_requirements()
    texts = [f"{r.get('says', '')} {r.get('expr', '')}"
             for r in _with_expr(rows) + _accept_rows(run)]
    return [t for t in brief_terms.uncovered(brief, texts) if t.lower() not in ast_.waived]


def _gate_done(ast_, run):
    left = uncovered_terms(ast_, run)
    if not left:
        return None
    return ("`done` REFUSED: these numbers and directions in the brief have no acceptance "
            "item or requirement: " + ", ".join(left)
            + ". Check each with `accept` or `require`, or `waive(term, reason)` it."), True


def _plus_done(run, args):
    rows, error = plus_requirements()
    if rows is None:
        return None                      # cannot read them: the product's gate decides
    give = args.get("give_up") or []
    given = {str(g.get("id") if isinstance(g, dict) else g) for g in give} if isinstance(give, list) else set()
    failing = [r for r in rows if not r["ok"] and r["id"] not in given]
    if failing:
        run.refusals = getattr(run, "refusals", 0) + 1
        return ("`done` REFUSED: your own requirements fail:\n"
                + "\n".join(f"  FAIL {r['id']}: {r['says']} -> {r['value']}" for r in failing)
                + "\nFix the design, or name the id in `give_up` with the reason."), True
    return None                          # then the product's acceptance gate


def _freecad_script(run, args, plus=False):
    code = str(args.get("code") or "")
    why = " ".join(str(args.get("why") or "").split())
    if not code.strip():
        return "`script` needs `code`.", True
    response = llm.send_request_to_fusion("execute_script", script=code, bare=True,
                                          with_assembly=True, with_plus=plus, render=False)
    ok = response.get("status") == "success"
    _apply(run, response, code, why, "script")
    if not ok:
        run.failures += 1
        err = str(response.get("error") or "")[-1500:]
        return f"FAILED (the design is unchanged):\n{err}", True
    run.actions += 1
    _plan_step(run, "script", why or "a FreeCAD script")
    stdout = str(response.get("stdout") or "").strip()[-1500:]
    text = (stdout + "\n" if stdout else "") + llm.state_digest(run.ctx.state)
    if plus:
        rows, error = plus_requirements()
        text += "\n" + (_plus_lines(rows) if rows is not None else
                        f"REQUIREMENTS: could not be checked ({error})")
        nudge = _brief_nudge(_with_expr(rows) + _accept_rows(run))
        if nudge:
            text += "\n" + nudge
    return text + run.acceptance_line(), False


def _accept_rows(run):
    """The acceptance items, as texts the brief nudge can read: an item names a
    brief's number as surely as a requirement does."""
    out = []
    for item in getattr(run, "items", None) or []:
        out.append({"says": str(item.get("says", "")),
                    "expr": json.dumps({k: v for k, v in item.items() if k != "says"},
                                       default=str)})
    return out


def _with_expr(rows):
    """Requirement rows with their expression text, for the brief nudge."""
    if rows is None:
        return []
    exprs, _ = _kernel_read("print('PX=' + repr({k: v['expr'] for k, v in "
                            "model.meta().get('plus', {}).get('requirements', {}).items()}))", "PX")
    exprs = exprs or {}
    return [{**r, "expr": exprs.get(r["id"], "")} for r in rows]


def summary(arm: str, ast_: ArmState) -> dict:
    return {"arm": arm, "programs": ast_.programs, "refused": ast_.refused,
            "layouts": ast_.layouts, "waived": ast_.waived}


def describe() -> str:
    return json.dumps({a: (list(b) if b else "product") for a, b in ARMS.items()})

